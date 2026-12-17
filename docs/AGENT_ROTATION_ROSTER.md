# Agent 轮值班名册（Agent Rotation Roster）

- 状态时点：**2026-12-17 20:25 (+0800)**；本轮起点 20:25，下一小时报告目标 **21:25 (+0800)**。
- 维护角色：独立 OKR / Moonshot 负责人；本名册只登记方向、槽位状态与排队事项，不登记可归属到个人的身份标识。
- 身份边界：VM 进程列表不能可靠映射 agent 身份，PID 不得归名；工作区目录列表仅是带标注的文件系统代理。所有 working/idle/done/terminated 计数均为**对话层在时点回报**，自动生成快照的 `active_count` 仍为 `null`。

## 1. 槽位总账（20:25 时点）

| 项 | 数值 | 口径 |
| --- | --- | --- |
| 累计登记 | 55 | 历史波次累计创建并登记的槽位，含已完成槽 |
| 工作槽构成 | 恢复旧槽 17 + 本轮新建 3 = 20 | 恢复槽：上一波次回收后重新进入工作；新建槽：本轮开立 |
| working | 20 | 当前在工作槽，达到平台 cap，无溢出 |
| idle | 35 | 待派 / 空闲池（波次归类，非当前并发） |
| done | 35 | 已完成并退出工作的槽（历史归类） |
| terminated | 0 | 无异常终止槽 |
| 平台 cap | 20 | 硬并发上限 |

口径说明：

- `idle` / `done` 为历史波次归类，与 `working` 不按互斥的当前状态求和；**当前并发只认 `working = 20`**。
- 不沿用旧快照的"20 活跃"自述，也不虚报 22 或 40 路并发；working 达到 cap 后新方向进排队队列，不挤槽。

## 2. 方向与双人槽位

四个业务方向各配 **实现槽 + 独立复核槽**；跨方向角色单列。槽位以方向角色登记，不写 agent ID。

| 方向 | 实现槽 | 独立复核槽 | 本轮关联证据 | 排队项 |
| --- | --- | --- | --- | --- |
| T1 独立厂商真值 | 实现 ×1 | 科学 / 独立复核 ×1 | `artifacts/verification/independent_truth_audit.json`；`tests/golden_manifest.json` 参考等级 | Q4 |
| T2 OpenARaw stride / LZF 可解码性 | 实现 ×1 | 后端红队 ×1 | `artifacts/verification/variant_evidence.json`；manifest `backend_status.openaraw` | 本地只读探针，无外部排队 |
| T3 真实 macOS | 实现 ×1 | 平台 / 独立红队 ×1 | `artifacts/verification/macos_actions.json`；`docs/DARWIN_BINARY_AUDIT.md`；`.github/workflows/real-fixtures.yml` | Q2、Q3 |
| T4 green 大样本导出与可复现性能 | 实现 ×1 | 性能公平性红队 ×1 | `artifacts/verification/green_streaming_performance.json`；`artifacts/verification/bench_write_latest.json` | Q5 |

跨方向角色（不占业务方向双人槽编制）：

- **OKR 负责人**：目标、判定标准与证据台账（`docs/OKR.md`、`docs/OKR_EVIDENCE.md`、本名册）。
- **Moonshot 规划**：四轨道可核查规划与证据引用（`docs/MOONSHOT.md`、`artifacts/verification/moonshot_evidence.json`）。
- **红队**：core / binary / writer / text / auxiliary / 性能公平性，独立于对应实现槽；实现与复核不得同槽自证。

## 3. 排队队列（阻塞 / 等待授权）

| 队列 | 事项 | 前置条件 | 当前状态 |
| --- | --- | --- | --- |
| Q1 | GitHub 认证 + 非强制 push | 所有者公开仓库，或提供带 scoped 权限的 token；认证后先 `ls-remote` / `fetch` 只读核对 ahead/behind | 未授权；匿名 404 / 403 / 401-equivalent，未 fetch，未 push |
| Q2 | Actions macOS 实跑 | Q1 远端可见后触发 workflow（push / PR / dispatch） | 0 observed run；B36 Open；无 runner 日志与计数 |
| Q3 | 本地 Mac 执行 | 本地 Mac 在线可用 | 本地 Mac 切换离线失败 |
| Q4 | 独立厂商真值补源 | 取得第二来源参考值，或在 manifest 显式标记 N/A | centroid 样本（copper/gold 等）无独立厂商数值参考；同后端对照不得替代 |
| Q5 | green 全量导出 + 独立回读 | green 语料在盘；受控慢路径；独立解析器回读 | 读取侧扫描对账一致；全量 mzML/CSV 导出与回读按策略 deferred |

排队规则：阻塞项先等前置条件，不在工作槽内硬挤；Q1/Q2/Q3 依赖外部授权，本地可做的只读核对与证据登记先行。

## 4. 轮换规则

1. **完成槽回收**：槽位交付并通过独立复核后退回 idle 池，下一波次再派；done 槽不重占工作槽，也不重复计入当前并发。
2. **cap 约束**：working 上限 20；达到 cap 后新方向进入 Q1–Q5 或 idle 池等待，不宣称超 cap 并发。
3. **状态刷新**：每小时快照由对话层回报 working / idle / done / terminated；自动收集器不得从进程列表或目录代理推算活跃数。
4. **禁止事项**：把 idle/done 计入当前并发；虚报 22/40；用 PID 把进程归名到具体方向；把静态检查或本地 Linux 结果记为 macOS / hosted 证据。

## 5. 时间与调度

- 本轮起点：**2026-12-17 20:25 (+0800)**；下一小时报告目标：**21:25 (+0800)**。
- 无人值守调度未实现：VM 内无 cron 守护进程、无用户 crontab、`at` 未安装、无聊天推送通道；快照仅手动调用 `scripts/hourly_validation.sh` 产出，不自动推送。
- 脚本内 `WINDOW_END` 常数（2026-12-18 09:00）为既有代码设置，本轮不改动；本名册的小时轮换节奏以对话层时点为准。

## 6. 边界

- 本名册未修改 `src/`、`tests/`、`benchmarks/`、`.github/` 或其他 worker 文档；未执行 push 或 remote 写操作，未创建提交。
- 计数与方向归属以对话层时点回报为准；复核时按 `docs/OKR_EVIDENCE.md` §8 规则重跑并回填，不沿用过期数字。
