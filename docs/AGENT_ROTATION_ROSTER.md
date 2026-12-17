# Agent 轮值班名册（Agent Rotation Roster）

- 状态时点：**2026-12-17 21:21 (+0800)**；HEAD 现场 `ffc6f1e941519757ca66d430b9ffc54974d9e6c6`（`docs(verification): distinguish stale pytest cache from regressions`）。
- 维护角色：编排板 + 独立 OKR / Moonshot 负责人；本名册登记方向、槽位状态、agent ID 与分工、完成后再派任务的轮换记录。
- 身份边界：VM 进程列表不能可靠映射 agent 身份，PID 不归名；工作区目录只是带标注的文件系统代理。下列 ID 取自编排板 `create_agent` / `send_message` 记录与各槽 `assignment.md`，状态以本时段对话层回报为准，不从进程列表或目录列表推算。

## 1. 槽位总账（21:17 时点）

| 项 | 数值 | 口径 |
| --- | --- | --- |
| 工作槽构成 | **原有 active 3 + 本轮新任务 17 = 20** | 原有槽：上一波次延续在跑的编排 / 主集成 / 遗留验证实现槽；新槽：本轮按新暴露集成任务开立 |
| working | 20 | 本时段实际在工作槽，达到平台 cap，无溢出 |
| 平台 cap | 20 | 硬并发上限；达 cap 后新方向进排队队列，不挤槽 |
| idle / done / terminated | 历史波次归类 | 不并入当前并发；本轮不沿用旧快照"恢复 17 + 新建 3"的拆分口径 |

口径说明：

- 当前并发只认 `working = 20`；`idle` / `done` 是历史波次归类，不与 working 按互斥状态求和。
- **完成槽原位轮换**：某槽交付并复核后退入可复用池，同一槽位改派下一项未闭环任务，不新开重复槽；轮换记录见 §4。
- 不虚报 22 / 40 路并发；编排板未回报的槽不计入 working。

## 2. 本时段槽位板（agent ID / 分工 / 状态）

### 2.1 原有 active（延续在跑，3 槽）

| Agent ID | 分工 | 状态 |
| --- | --- | --- |
| `o_000zDW2l63A` | 编排 / 研发总监：拆派任务、回收完成槽、维护排队队列、汇总证据 | running |
| `m_0cwrBVM9LiW` | 主集成：跨模块接口衔接、工作树集成与一致性 | running |
| `s_000zDW2PFPw` | 遗留持续验证：真实样本端到端黄金测试（`test_real_samples.py` / `golden_manifest.json` / `VALIDATION.md`） | running（延续槽） |

> 遗留归档 / 下载器槽 `s_000zo4pXyPx`（B34 公开数据清理与 `fetch_rainbow_fixtures.py`）仍被编排板反复唤起 running；如本时段计数需核减，以编排板回报为准，不据目录活动自行归类。

### 2.2 本轮新任务槽（17 槽，均由 `o_000zDW2l63A` 开立，21:01–21:02 +0800）

| Agent ID | 标题 / 分工 | 产出（证据 / 测试） | 状态 |
| --- | --- | --- | --- |
| `s_000zqAG7toT` | 提交完整性核查：找出干净 detached worktree 会缺失的未跟踪必需文件，复核 linked-worktree 测试 | `docs/WORKTREE_COMMIT_COMPLETENESS.md`、`artifacts/verification/worktree_commit_completeness.json` | running |
| `s_000zqAG77Vo` | psims / validation extra 当前 HEAD 干净 venv 验收：amber 解码 + mzML 写出 + pyteomics 回读 500 scans / 103000 peaks | `docs/VALIDATION_EXTRA_CURRENT_HEAD.md`、`validation_extra_current_head.json` | running |
| `s_000zqAG7iWb` | 证据时间声明独立红队：未来时间、计划冒充实测、旧 HEAD / 旧计数混入、本地路径泄漏 | `docs/EVIDENCE_TIME_CLAIM_REDTEAM.md`、`evidence_time_claim_redteam.json` | running |
| `s_000zqAG79mF` | 当前 HEAD 完整套件：独立 detached worktree + 固定下载夹具，跑全量 pytest 并逐项分类 | `artifacts/ci/current_head_full_suite.log`、`current_head_full_suite.json` | running（结果未返回，不得据此宣称全套绿） |
| `s_000zqAG7xvG` | ABF 元数据对抗红队：strict / resample 两分支、显式 null、JSON 可序列化、非有限值、native_metadata 投影一致 | `tests/test_auxiliary_abf_metadata_adversarial.py`、`docs/AUXILIARY_ABF_METADATA_ADVERSARIAL.md` | running |
| `s_000zqAG7BDx` | 显式 profile 语义独立红队：centroid=False/hrms=True 只选 MSProfile、混回 MSPeak 排除、缺 lzf 报 DependencyError | `tests/test_explicit_profile_semantics_redteam.py`、`docs/EXPLICIT_PROFILE_SEMANTICS_REDTEAM.md` | running |
| `s_000zqAG7OKA` | OpenARaw 默认语义复核：默认 rainbow 回退 centroid 优先；显式 False 保持 profile；delegate 不消费选项时行为不伪变 | `tests/test_openaraw_centroid_default.py`、`docs/OPENARAW_CENTROID_DEFAULT.md` | running |
| `s_000zqAG7bnc` | **green 全量单文件 mzML 独立回读**：pyteomics 流式逐谱核对 scan / peak 数、有限 m/z 强度、RT / 通道映射与抽样数值 | `scripts/verify_green_full_mzml.py`、`docs/GREEN_FULL_MZML_READBACK.md`、`green_full_mzml_readback.json` | **in progress**（回读产物尚未写出；见 §3 Q5） |
| `s_000zqAG7QUX` | MS2 / precursor 语义差距分析与最小合成契约：MS level、precursor m/z/charge、isolation window、CE 现状盘点 | `tests/test_ms2_precursor_contract_redteam.py`、`docs/MS2_PRECURSOR_GAP.md` | running |
| `s_000zqAG7duX` | Notebook 干净克隆验收：clean worktree 执行 `quickstart.ipynb` 公开夹具路径，查 home 路径泄漏与验收缺口 | `tests/test_notebook_path_hygiene.py`、`docs/NOTEBOOK_CLEAN_CLONE.md`、`notebook_clean_clone.json` | running |
| `s_000zqAG74kK` | Darwin / 时钟作用域独立红队：锁 age 用同一 wall clock，转换 elapsed 仍 perf_counter，RT 不用 wall-clock；注释 `time.time()` 不触发 | `tests/test_wall_clock_scope_redteam.py`、`docs/WALL_CLOCK_SCOPE_REDTEAM.md` | running |
| `s_000zqAG7s1O` | 集成清单实时刷新：HEAD / 已提交修复 / 开放项 / 20 槽分工，共享 WIP 失败不计 HEAD | `docs/INTEGRATION_MANIFEST.md`、`integration_manifest.json` | running |
| `s_000zqAG769n` | 分发产物审计：隔离 build sdist/wheel，检查 NOTICE / extras / 无真实样本与本机路径，wheel 安装 CLI + writer smoke | `docs/DISTRIBUTION_ARTIFACT_AUDIT.md`、`distribution_artifact_audit.json` | running |
| `s_000zqAG7Jb3` | real-fixture 日志解析对抗红队：多旧 terminal 摘要、前文引用基线、伪 terminal 后缀、截断、重复计数、总和不一致 | `tests/test_real_fixture_log_parser_adversarial.py`、`docs/REAL_FIXTURE_PARSER_ADVERSARIAL.md` | running |
| `s_000zqAG7WRg` | 证据脱敏对抗红队：JSON 数值保真、home / session 路径、file URI、盘符 / UNC、转义 Unicode、误替换科学数值 | `tests/test_evidence_sanitizer_adversarial.py`、`docs/EVIDENCE_SANITIZER_ADVERSARIAL.md` | running（红队交付后槽位轮换，见 §4） |
| `s_000zqAG7LI7` | flock 进程崩溃语义红队：持锁进程 SIGKILL 后另一进程获锁、非阻塞超时、fork 继承 / payload 描述符风险、多进程唯一进入、unlock 后无 unlink 竞态 | `scripts/probe_flock_crash_semantics.py`、`tests/test_flock_process_redteam.py`、`docs/FLOCK_PROCESS_REDTEAM.md`、`flock_process_redteam.json` | running |
| `s_000zqAG7YQW` | OKR / Moonshot 与发布阻断刷新：闭合 D4 / ABF / L1L2 / F01F04 / 当前 HEAD 全套 / green mzML / MS2 差距；外部 B36、认证 push、数据授权保持开放 | `docs/OKR.md`、`docs/MOONSHOT.md`、`docs/CURRENT_RELEASE_BLOCKERS.md` | running |

### 2.3 本轮实现 / 轮换槽（不在 17 红队 / 复核新槽内，单列）

| Agent ID | 分工 | 状态 |
| --- | --- | --- |
| `s_000zqAGg180` | **F01 / F04 真实 fixture 门实现**：parser 只取最后一个合法 terminal 摘要并校验节点总数；workflow `if: always()` 接守卫；显式 import lzf，对 amber profile 通道存在及 scans=500 / peaks=103000 硬断言 | **in progress**（parser 本地加固中；守卫接入 workflow 步骤与 hosted 运行证据未返回） |
| `s_000z4vfGnOs` | 证据脱敏缺陷修复：承接 `s_000zqAG7WRg` 红队 27 例（交接 14 passed / 13 failed），保 JSON 结构保真、路径边界与转义处理、损坏 JSON 干净报错 | **completed**：对抗 27 passed / 0 failed，既有卫生 13 passed / 0 failed；未提交、未扫历史 |

## 3. 排队队列与在执行项

| 队列 / 编号 | 事项 | 前置条件 | 当前状态 |
| --- | --- | --- | --- |
| Q1 | GitHub 认证 + 非强制 push | 仓库公开，或提供 scoped token；认证后 `ls-remote` / `fetch` 只读核对 ahead/behind | 未授权；匿名 404 / 403 / 401-equivalent；`refs/remotes/*` = 0；未 fetch、未 push |
| Q2 | Actions macOS hosted run | Q1 远端可见后触发 workflow | 0 observed run；B36 open；无 runner 日志与计数 |
| Q3 | 本地 Mac 执行 | 本地 Mac 在线可达 | 本地 Mac 离线 |
| Q4 | 独立厂商真值补源 | 第二来源参考值，或 manifest 标 N/A | copper/gold/centroid 缺独立数值真值；同后端对照不得替代 |
| Q5 | green 全量 mzML 导出 + 独立回读 | green 语料在盘；受控慢路径；独立解析器回读 | **in progress**：`s_000zqAG7bnc` 正在流式回读约 1.04 GiB 派生 mzML；回读 JSON / 报告尚未写出，**不是 deferred，也不得据未返回结果宣称回读通过** |
| F-01 | real-fixture 非 skip 真实用例下限守卫 | parser 加固完成；workflow 步骤接入；hosted 运行 | **in progress**：`s_000zqAGg180` 本地加固 parser；workflow 守卫步骤与下限硬断言尚未接线到 `.github/workflows/real-fixtures.yml` |
| F-04 | macOS 缺 python-lzf 时 profile 通道不静默降级 | import lzf + amber profile 通道存在 / scans / peaks 硬断言；macOS runner 覆盖 | **in progress**：reader 侧请求门控已在提交 `95c976e` 修正；runner 侧硬断言与 macOS 运行证据待 F01 槽一并闭合 |
| MS2 | 前体 / 隔离窗口 / CE 字段提升与透出 | reader、mzML writer、manifest / CLI 契约对齐 | running：`s_000zqAG7QUX` 差距分析 + 最小契约；gap reader 失败用例普通保留，未 xfail / skip |

## 4. 轮换规则与本轮轮换记录

1. **完成槽回收 / 原位再派**：槽位交付并通过独立复核后退回可复用池；下一项未闭环任务在同一槽位改派，不新开重复槽。
2. **本轮轮换实例**：`s_000zqAG7WRg` 完成证据脱敏对抗红队交付后，其修复任务由 `s_000z4vfGnOs` 槽承接（`tests/test_evidence_sanitizer_adversarial.py` 27 例修复）；该槽为完成槽原位再派，不计新增并发。
3. **cap 约束**：working 上限 20；达 cap 后新方向进 Q1–Q5 或可复用池等待，不宣称超 cap 并发。
4. **状态刷新**：每时段快照由编排板 / 对话层回报 working / idle / done / terminated；自动收集器不得从进程列表或目录代理推算活跃数。
5. **禁止事项**：把 idle/done 计入当前并发；虚报 22/40；用 PID 把进程归名到方向；把静态检查或本地 Linux 结果记为 macOS / hosted 证据；把在执行任务记为已 deferred 或已通过。

## 5. 时间与调度

- 本轮时点：**2026-12-17 21:17 (+0800)**；下一小时报告目标 **22:17 (+0800)**。
- 无人值守调度未实现：VM 内无 cron 守护进程、无用户 crontab、`at` 未安装、无聊天推送通道；快照仅手动调用 `scripts/hourly_validation.sh` 产出，不自动推送。
- 脚本内 `WINDOW_END` 常数（2026-12-18 09:00）为既有代码设置，本轮不改动；小时轮换节奏以对话层时点为准。

## 6. 边界

- 本名册未修改 `src/`、`tests/`、`benchmarks/`、`.github/` 或其他 worker 文档；未执行 push 或 remote 写操作，未创建提交。
- **当前 HEAD 完整套件仍在执行（`s_000zqAG79mF`），无最终全套绿结论**；任何"全套通过 / 全平台 / 任意格式 / 100×"表述在对应证据返回前不得写入验收结论。
- 计数与方向归属以编排板对话层时点回报为准；复核时按 `docs/OKR_EVIDENCE.md` §8 规则重跑并回填，不沿用过期数字。
