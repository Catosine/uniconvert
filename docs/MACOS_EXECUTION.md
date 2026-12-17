# macOS GitHub Actions 执行核验（B36 边界）

> 结论先行：**截至本地 HEAD `9a14151`，未观察到任何已执行的 macOS Actions 运行记录，Main 的独立 real-fixtures workflow 也尚无 hosted run。** 远端 origin `https://github.com/Catosine/uniconvert.git` 未认证（`gh` 未登录、无 token），本地 Mac 离线；匿名不可达（网页 404、`ls-remote` 要求凭据、REST 核心端点 403 限流），Actions runs、job、日志、commit SHA 均不可见。`.github/workflows/ci.yml` 中声明的 `macos-latest` 矩阵仅是 YAML 声明，**不构成 macOS 通过证据**。本文件汇入的 Linux 实测与静态推导结果均不得记为 macOS 通过；B36（No visible macOS execution evidence）仍为开放阻断。

## 1. 范围、归属与职责划分

- **本文件归属**：核心 `ci.yml` 的 macOS 矩阵衔接与 B36 边界记录；对应静态检查为 `tests/test_ci_workflow.py`。
- **本地检出**：`<workspace-root>/uniconvert-public`；HEAD `9a14151e2257ca1e1c17c35ada54c936294737b8`（`ci(macos): add verified real-fixture decoding and readback job`）；origin `https://github.com/Catosine/uniconvert.git`；本地不存在 `refs/remotes/origin/*` 引用，尚未从远端 fetch 过任何分支或标签。
- **职责划分**：真实夹具跨平台 job 由 Main 在独立 workflow `.github/workflows/real-fixtures.yml` 及其独立静态测试/文档中维护。本 `ci.yml` **不重复添加** real-fixtures job，本文件也不转述该独立 workflow 的矩阵、依赖或步骤。
- **证据快照**：
  - `artifacts/verification/macos_actions.json` — 2026-12-17 18:23 匿名探测快照（本仓库归档时随核心边界一并保留）。
  - Main 侧 `artifacts/verification/github_remote_state.json` — 当前克隆 HEAD 下的远端状态与逐条探测记录。
  - 本轮 Linux/静态证据汇总：`docs/HOURLY_RELEASE_EVIDENCE.md`。

## 2. 远端可见性（匿名访问）

结论级事实，逐条探测见上述两份证据 JSON，本文件不重复抄录：

- 仓库主页、`/actions`、分支目录、本地 HEAD commit、raw workflow、状态徽章与 atom feed 匿名 404；`git ls-remote` 要求用户名凭据；REST 核心端点匿名额度耗尽（403），仓库元数据无法读取。
- **歧义（必须如实保留）**：GitHub 对不存在的仓库、私有仓库、已删除/改名仓库返回相同 404。匿名证据不能区分「私有被隐藏」「已删除或改名」「代码从未推送到该 origin URL」三种情形；不得据此断言远端私有、不存在，或断言本地任意提交已经推送成功。

## 3. macOS 运行证据

| 项目 | 结果 |
| --- | --- |
| 公开可见的 macOS workflow run | 无（`run_count = 0`） |
| runner 操作系统 / 架构 | 未观测到，记为 `null` |
| Python 版本与架构 | 未观测到，记为 `null` |
| 通过 / 失败 / 跳过测试数 | 未观测到，记为 `null` |
| 失败用例与日志 | 无日志可取，记为 `null` |
| 结论 | 没有任何已执行的 macOS runner 结果可供提取 |

## 4. `ci.yml` 核心矩阵声明（不是执行记录）

本地 `.github/workflows/ci.yml`（workflow 名称 `CI`）声明的静态配置：

- 例行 `test` job：矩阵 OS `ubuntu-latest`、`macos-latest`；Python `3.10` / `3.12` / `3.13`；`fail-fast: false`。
- 触发事件：push 到 `main`、pull_request 到 `main`、`workflow_dispatch`。
- 例行测试命令：`python -m pytest tests/ -q -m "not external and not slow"`。
- `large-corpus` job：仅 `workflow_dispatch` 手动触发，`ubuntu-latest`，夹具地址取自 secrets/vars，**不覆盖 macOS**，也不引用公开夹具下载脚本。
- `tests/test_ci_workflow.py` 仅用 PyYAML 解析 `ci.yml` 核对矩阵、步骤与密钥边界；它在本地 Linux 上跑通只证明 **YAML 结构正确**，不等于 macOS 上实际执行通过。

> 纪律：上述矩阵条目只能记为「声明」，不得在任何报告中表述为「macOS CI 通过」。本地 Linux 环境的执行结果不属于本 macOS Actions 核验范围，不计入本表。

## 5. 本轮 Linux 实测与静态推导证据索引（均非 macOS 执行）

下表为本轮汇入 B36 边界的证据；平台除标注外均为 Linux x86_64、Python 3.12.11。**这些结果只覆盖对应 Linux 环境/静态检查，不能外推为 macOS runner 通过。**

| 证据 | 产物 / 测试 | 环境 | 实测数 | 类别 | 边界 |
| --- | --- | --- | --- | --- | --- |
| Wheel 隔离环境 amber 转换回读 | `artifacts/verification/wheel_real_output.json` | Linux，wheel 装入隔离 venv（源码不在 `sys.path`） | amber 500 scans / 103000 peaks；pyteomics 回读计数/RT/数组一致，`mismatch_count=0` | Linux 实测 | 审计 venv 手动补装 psims；不重复 real-output 套件 |
| Python 3.10 下限 | `artifacts/verification/python310_floor_audit.json` | Linux，CPython 3.10.12，独立 uv venv | 2 个矩阵单元（NumPy 1.26.4 / 2.2.6）各 6 项，合计 **12 passed / 0 failed**；orange 469 scans 两单元一致 | Linux 实测 + 静态（compileall、extra 下界 dry-run） | numpy 1.26.x 下界未单独固定实跑 |
| Python 3.13 smoke | `artifacts/verification/python313_smoke.json` | Linux，CPython 3.13.6（uv 拉取，非系统解释器、非 CI 矩阵），NumPy 2.5.5 | **7 passed / 0 failed**；orange 469 scans、1 色谱通道 | Linux 实测 | 非托管 3.13 runner 执行 |
| mzML 可移植性 | `artifacts/verification/mzml_portability_audit.json` | Linux，wheel 隔离 venv | **34 passed / 0 failed / 0 skipped**；三种落点评测字节一致，mzML 1.1.0 XSD 校验通过 | Linux 实测 | — |
| Darwin 二进制可移植性 | `docs/DARWIN_BINARY_AUDIT.md`、`tests/test_darwin_static_portability.py` | Linux 沙箱内合成 POSIX 原语 + 读码/AST | **39 passed** | 静态推导 | 未在 macOS/Darwin 真机或 runner 执行；合成用例不读真实采集数据 |
| 平台静态断言 | `tests/test_platform_static.py` | Linux | **19 passed** | 静态推导 | 仅元数据/源码静态检查 |
| Casefold 路径红队 | `tests/test_casefold_redteam.py` | Linux，Python 3.12 | 当前实跑 **13 passed** | Linux 实测 | 针对大小写不敏感卷（APFS/HFS+）路径歧义风险；非 Darwin 运行；独立报告 `docs/CASEFOLD_REDTEAM.md` 记录的是更早基线 |
| CI 工作流静态断言 | `tests/test_ci_workflow.py` | Linux | **17 passed** | 静态推导 | 仅 PyYAML 解析矩阵/步骤/密钥边界，不证明 runner 执行 |

### 5.1 Main real-fixtures workflow：尚无 hosted run

- `.github/workflows/real-fixtures.yml`（Main 维护）在 push/PR/dispatch 时声明 ubuntu + macOS × Python 3.12 矩阵；**截至 HEAD `9a14151` 远端无对应 hosted run**，macOS 作业未在托管 runner 执行。
- `logs/real_fixture_ci_rehearsal.log` 的 **58 passed / 4 skipped** 是 Linux 本地沙箱预演（4 个 skip 为默认关闭的大样本/次级用例），不是托管 Actions 证据，也不含 macOS 结果。
- **F-01（High，待 Main workflow 侧处理）**：real-fixtures pytest 步骤列出测试文件，但未对「实际执行的非 skip 真实用例」设下限守卫；缺后端/解析器时可能仅合成/对象图用例转绿。建议计数非 skip 真实用例并在低于阈值时失败，断言四个 bundle 均打开并产出谱图。证据：`.github/workflows/real-fixtures.yml:56-64`、`tests/test_masshunter_rainbow.py:35-39`。本 `ci.yml` 与本文件不补该守卫。

### 5.2 认证与本机状态

- GitHub：`gh` 未登录、`GITHUB_TOKEN` 为空；未创建会话、未 push、未 fetch。
- 本地 Mac：离线，无 Darwin 真机执行记录。
- 远端可见性：匿名不可知（见 §2 与 `github_remote_state.json`），不得断言私有/不存在/已推送。

## 6. 触发评估

- 是否尝试公开 API 触发：**否**。
- 匿名公开 API 能否触发：**不能**。`workflow_dispatch` 的 dispatch 接口需要带 `workflow` 作用域的已认证凭证和仓库写权限；当前无可用凭证，仓库匿名不可达，匿名请求将被 401/403 拒绝。
- 关闭 B36 的前提：仓库可见，或提供 scoped token；随后在 Actions 实跑 `macos-latest` job（核心矩阵，或 Main 的独立 real-fixtures workflow），并回填 runner 镜像、Python 版本/架构、测试总数、失败明细与 job 日志。

## 7. 边界

- YAML 矩阵条目是声明，不是执行证据；未从 workflow 文件推断任何 macOS 结果。
- §5 的 Linux 实测与静态推导证据不外推为 macOS 通过；Darwin 相关条目仍为静态/合成结论。
- 未修改 workflow、remote、分支或引用；未 push；未改动 Main 的独立 workflow 及其独立静态测试/文档。
- 若后续远端状态或 Actions runs 发生变化，以重新探测到的 run / job / log 为准，再回填本文件与证据 JSON。
