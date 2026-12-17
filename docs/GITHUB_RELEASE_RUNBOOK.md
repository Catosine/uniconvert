# GitHub 认证 / 推送发布运行手册

- 状态：**预案（plan-only）**。本手册描述认证完成之后应执行的步骤；在编写本环境时**未创建登录会话、未配置凭据、未执行任何 push、未改动远端**。
- 适用仓库：本地路径 `<workspace-root>/uniconvert-public`，git origin `https://github.com/Catosine/uniconvert.git`。
- 远端可见性核实记录：`artifacts/verification/github_remote_state.json`（匿名探针，2026-12-17T20:28:29+08:00）。
- 仓库内证据：`.github/workflows/ci.yml`、`.github/workflows/real-fixtures.yml`（Main 提交 `9a14151`，本槽未改动）、`docs/BLOCKERS.md`、`docs/CEO_ACCEPTANCE.md`、`docs/RELEASE.md`、`artifacts/verification/public_history_scan.json`、`artifacts/verification/public_history_audit.json`、`logs/public_clean_clone_suite.log`、`logs/real_fixture_ci_rehearsal.log`。
- 当前本地 HEAD：`9a14151e2257ca1e1c17c35ada54c936294737b8`（63 commits）；origin 尚未经认证 push。

## 1. 当前结论（匿名核实）

匿名条件下能确认的事实与不能确认的事实，均以 `artifacts/verification/github_remote_state.json` 为准：

- 账号 `Catosine` 存在（web 200）。
- `Catosine/uniconvert`（及备选名 `Catosine/uniconvert-public`）web / raw / atom / commit 页面全部 404；匿名 `git ls-remote origin` 被要求凭据，未列出任何 ref；REST 端点因匿名速率限额返回 403。
- 匿名证据**无法区分**以下四种情形：私有仓库被隐藏、仓库不存在、仓库已删除/改名、代码从未推送。因此：
  - 不得在报告或 release 说明中断言远端「已是私有」「已是公开」「不存在」或「已推送」。
  - 探针时点 HEAD `b4f7b38` 在远端不可解析；其后本地推进到 `9a14151`，该新 SHA 未再做匿名探针。origin 从未认证推送，认证并 fetch 之前，无法计算 ahead/behind。

## 2. 推送前门禁（以当前 HEAD 实际复核为准）

### 2.1 历史净化与 fixture 权利：B34 已关闭（非未决）

当前 `docs/BLOCKERS.md` 登记 **B34 Closed**：公开代码不携带未决测量数据；用户通过固定上游 commit 的下载器按需获取 fixture，并逐文件 SHA-256 校验；历史已改写、Notebook 已净化恢复、公开克隆复验通过。

本次在当前 HEAD `9a14151` 上重新做了历史复核（不套用旧仓库旧扫描数字，本地开发仓库 agilent-raw 仅作对照基线）：

- 独立全历史审计 `artifacts/verification/public_history_audit.json`（基点 `b4f7b38`，`9a14151` 的直接祖先）：62 commits、520 对象、245 blobs、156 条历史路径，**0 条禁用路径命中、0 二进制 blob、0 内嵌真实 PNG**，verdict `clean`。
- `9a14151` 增量复核：63 commits、533 可达对象、251 blobs；该提交仅新增 `real-fixtures.yml`、`test_real_fixture_workflow.py`、README/文档与 Linux 预演日志，路径级扫描**0 条** fixture/派生信号/内嵌图片命中；`git fsck` 无悬空/不可达对象。
- 旧扫描 `artifacts/verification/public_history_scan.json` 的基点 `ffad3458a9fdef59ceafd8f4f5ede7886cb9adeb` 是当前 HEAD 的祖先；旧计数为 449 个历史对象路径、0 禁用、0 内嵌真实 PNG，属净化基点数字，不直接套作 HEAD 新计数。
- 干净公开克隆：`logs/public_clean_clone_suite.log` 记录 **928 passed / 0 failed / 19 skipped**（共收集 947）；扩展真实语料 93/93 单独通过。
- 真实 fixture 流程 Linux 本地预演：`logs/real_fixture_ci_rehearsal.log` 记录 **58 passed / 4 skipped**（4 个 skip 为默认关闭的 opt-in 大样本 green 用例）；这是 Linux 沙箱预演，不是托管 runner 证据。

权利运行模式（当前）：代码公开；4 个真实采集切片**不提交、不随分发包携带**，仅由 `scripts/fetch_rainbow_fixtures.py` 从固定上游 commit 按需下载到 gitignored 的本地 `tests/fixtures/`，逐文件相对路径 + SHA-256 校验。

### 2.2 权利文档口径：已与当前 HEAD 对齐（原不一致已处理）

`docs/FIXTURE_DATA_RIGHTS.md` 曾保留历史改写前的措辞（B34 开放、历史仍残留 fixture/派生产物/内嵌 PNG）。本轮已按当前 HEAD `9a14151` 复核并更新该文档：本地分支与可达历史已净化、B34 按 `BLOCKERS.md` 关闭、origin 尚未认证 push、远端可见性不可知；上游证据事实、数据法律授权未决的边界与 opt-in 下载契约保持不变。

实测相关文档/归档静态子集（`test_public_archive.py`、`test_docs_license.py`、`test_ci_workflow.py`、`test_real_fixture_workflow.py`）：**56 passed / 1 failed**；归档扫描 3 项单独 **3 passed**。唯一失败为 `test_docs_do_not_claim_other_vendor_formats`，命中另一 worker 未跟踪文档 `docs/RELEASE_CLAIMS_AUDIT.md` 中的厂商格式字样，与本权利文档及历史净化结论无关，留该文档负责人处理。

保留边界：数据法律授权仍未取得书面许可，B34 关闭仅代表分发通道隔离；远端/fork/镜像核对待首次推送后进行。

### 2.3 仍开放的发布阻断：B36

- **B36 未关闭**：尚无托管 macOS runner 执行证据（本地 Mac 离线，匿名 Actions 探针不可见）。需在可见提交上跑通 macOS Actions 并留存作业日志与测试计数。见 `docs/BLOCKERS.md`。
- 版本口径：0.1.0 Alpha 开发快照；不得表述为稳定版、生产可用、全平台验证完成或已推送 GitHub。

### 2.4 推送前本地核对

重跑例行测试并核对计数，不复用过期日志；确认待推送提交中无 fixture 二进制、凭据、令牌、`.research/` 或临时文件（以 `MANIFEST.in` / `.gitignore` 与打包排除结论为准）。

## 3. 认证（在具备授权的终端执行）

本环境不代执行；认证由负责人或授权操作者在受控终端完成。可选方式：

1. **GitHub CLI 设备流**（推荐）：
   ```bash
   gh auth login
   # 选择 GitHub.com → HTTPS → 浏览器/设备码登录；完成后回写凭据
   gh auth status            # 必须显示已登录账号
   ```
2. **PAT（细粒度令牌）**：仅按需授予仓库 `contents:read/write`、`actions:read`；令牌只存于本机凭据管理器或环境变量，**不得写入 `pyproject.toml`、CI 配置、文档或提交**。
3. 认证后确认身份与 origin 一致：
   ```bash
   git remote -v
   gh repo view Catosine/uniconvert --json name,visibility,defaultBranchRef
   ```
   若 origin 指向的 owner/名称与预期不符，先由负责人确认目标仓库，再继续；不要在未核对 URL 的情况下推送。

## 4. 认证后只读核对（先读，不写）

```bash
# 列出远端 ref（认证后应能读到分支/标签）
git ls-remote origin

# 取远端引用到本地跟踪分支，不改动工作区
git fetch origin

# 比对本地 main 与远端默认分支
git rev-parse main
git rev-parse origin/<default-branch>
git status -sb
git log --oneline --left-right main...origin/<default-branch>
```

核对要点：

- 远端默认分支名、可见性（public/private）、是否已有提交，以认证后命令输出为准，并回填 `github_remote_state.json`。
- 若远端已存在提交：判断本地是 ahead / behind / diverged；**diverged 时先协商基线，不直接覆盖远端历史**。
- 若远端为空仓库：记录「全新远端，尚无提交」，再进入 §5。
- 额外核对：远端、fork、镜像或本地缓存副本是否仍存在历史改写前的旧克隆；本次复核仅覆盖当前 HEAD 可达对象与本地对象库。

## 5. 非强制推送

- 常规、非强制推送（首次建立跟踪关系）：
  ```bash
  git push -u origin main
  ```
- **禁止**对 `main` 使用 `--force` / `--force-all`。`--force-with-lease` 仅在同时满足以下条件时才可考虑：维护者明确书面确认、push 前已用 `git ls-remote` 核对远端当前 SHA、本地基于最新远端提交；否则一律退回。
- 推送后立即校验远端 SHA 与本地一致：
  ```bash
  git ls-remote origin main
  git rev-parse main
  # 两个 SHA 必须相同
  ```
- 只推送授权范围内的分支；不推送本地临时分支、`.research/`、本地未跟踪凭据或大体积 fixture 目录（以 `MANIFEST.in` / `.gitignore` 与打包排除结论为准）。

## 6. Actions 观察（两套工作流，区分触发与平台）

本地工作流定义：`.github/workflows/ci.yml` 与 `.github/workflows/real-fixtures.yml`。推送后在 Actions 页面核对，不要把本地结果记为远端 CI 结果。

### 6.1 例行工作流 `ci.yml`（name: CI）

- 触发：push `main` / pull_request `main` / `workflow_dispatch`。
- 矩阵：`ubuntu-latest` + `macos-latest` × Python 3.10 / 3.12 / 3.13。
- 测试命令（工作流内）：`python -m pytest tests/ -q -m "not external and not slow"`；随后构建 wheel/sdist、隔离 venv 安装冒烟与 CLI 冒烟。
- 手动 `large-corpus` 作业：`runs-on: ubuntu-latest`，`if: github.event_name == 'workflow_dispatch'`，绑定 `environment: corpus`；**不在 push / pull_request 上自动运行**，fixture 来源、令牌、校验和通过仓库 secrets / variables 在运行时配置，工作流内不硬编码。

### 6.2 真实 fixture 工作流 `real-fixtures.yml`（name: Real Agilent fixtures）

- 触发：push `main` / pull_request `main` / `workflow_dispatch`。
- 矩阵：`ubuntu-latest` + `macos-latest` × Python 3.12；无需仓库 secrets，不执行厂商二进制。
- 步骤：可编辑安装 `[rainbow,lzf,validation]` → 运行 `scripts/fetch_rainbow_fixtures.py --fixtures amber orange copper gold`（固定上游、SHA-256 校验）→ 在 `test_integration_regressions.py`、`test_masshunter_rainbow.py`、`test_real_samples.py`、`test_real_output_readback.py`、`test_standalone_channels.py` 上跑真实解码与独立回读；日志作为 artifact 上传。
- 工作流静态契约由 `tests/test_real_fixture_workflow.py` 校验；上述工作流与该测试均为 Main 提交 `9a14151` 纳入版本，本验收槽不覆盖、不改动。
- 该工作流的 macOS 作业是关闭 B36 的关键观察对象；在拿到托管 macOS run 日志之前，macOS 一律记为「未执行 / 待观察」。本地 `logs/real_fixture_ci_rehearsal.log`（58 passed / 4 skipped）是 Linux 彩排证据，不是托管 macOS 执行证据；远端目前无对应 run。

### 6.3 观察记录项

run URL、触发事件、工作流名、平台、Python 版本、测试通过/失败/跳过计数、wheel 构建与冒烟结果、artifact 日志链接。被 `concurrency.cancel-in-progress` 取消的旧 run 不计入通过结果。

## 7. 防重复推送

1. 推送前：`git ls-remote origin <branch>` 记录远端当前 SHA；`git status -sb` 确认待推送提交列表。
2. 同一 ref 不重复推送同一已存在 SHA；若上次 push 中断，先核对远端 SHA 是否已等于本地，再决定是否补推。
3. 标签由发布流程显式创建；不在推送时附带未评审的 tag。
4. 两个工作流均设 `concurrency: cancel-in-progress: true`；重复 push 触发的旧 run 会被取消，记录时以最新 run 为准。
5. 推送后回填远端 SHA、run URL 到对应验证产物，避免下一轮基于过期状态重复推送。

## 8. 历史保护

- **默认保护**：`main` 不 force-push；不改写已发布到远端的历史。
- 净化历史已在本地完成并经 §2.1 复核；推送后应在远端克隆上再核对一次：分支 tip 与全部历史不含未决 fixture 二进制、派生信号产物、内嵌真实 PNG。
- 若发现远端、fork、镜像或缓存副本仍含改写前历史，处置属维护者决策：在干净克隆上用 `git filter-repo`（或 BFG）清理，重跑打包排除核验与 clean-clone 测试，协调所有既有克隆重新克隆或按指引迁移；清洗历史如需覆盖已有远端，必须先在维护者确认的基线之上，按 §5 的非强制/lease 规则执行，并保留回滚 ref 备份。
- 权利口径以 `docs/FIXTURE_DATA_RIGHTS.md` 与法务确认为准；B34 当前登记为 Closed，但其文档措辞与现状的不一致需负责人核对（§2.2）。

## 9. 中止与回滚条件

出现以下任一情况，停止推送/发布，回到负责人决策：

- 认证后发现远端可见性、owner 或默认分支与预期不符；
- 本地与远端 diverged 且基线未协商一致；
- 例行 CI 或真实 fixture 作业在任一受支持平台上失败，或真实 fixture 回读/校验不一致；
- 推送前发现未排除的 fixture 二进制、凭据、令牌或临时文件进入待推送提交；
- 远端/镜像/缓存副本被发现仍含改写前历史，且处置方案未定；
- B36 未关闭却准备宣称全平台验证完成或公开发布。

回滚仅限：撤回已推送到分支的新提交（常规 revert，非 force-push）；已发布标签/发布物的处理由负责人决定。

## 10. 推送后证据回填

- 更新 `artifacts/verification/github_remote_state.json`：远端可见性、默认分支、远端 HEAD SHA、fetch 后的 ahead/behind、认证账号。
- Actions 结果（工作流名、平台、Python、计数、run URL、日志）写入对应验证产物；未观察到的项目写「未执行 / 待观察」，不得写成已通过。
- 本手册的预案步骤一旦实际执行，应在对应验证产物中记录执行时间、执行者、命令输出与证据链接；本文件本身不替代验收报告。
